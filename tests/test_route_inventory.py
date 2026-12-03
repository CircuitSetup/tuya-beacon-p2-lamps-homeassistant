import asyncio
import sys
import unittest
from pathlib import Path
from types import SimpleNamespace

sys.path.insert(0, str(Path(__file__).resolve().parents[1] /
                       "homeassistant/custom_components/xlights_beacon"))
import frames


class RouteInventoryTests(unittest.TestCase):
    def test_inventory_routes_bind_to_their_own_universe_and_registry_identity(self):
        rows = [
            {"id": "beacon", "transport": "beacon", "universe": 1, "start_channel": 510},
            {"id": "wifi", "transport": "ha", "universe": 2, "start_channel": 510,
             "entity_registry_id": "stable-registry-id"},
        ]
        route, wifi = frames.read_inventory_routes(rows)
        self.assertEqual((route.lamp, route.universe, route.channel), ("beacon", 1, 510))
        self.assertEqual((wifi.lamp, wifi.universe, wifi.registry_id), ("wifi", 2, "stable-registry-id"))
        universe = SimpleNamespace(get_channel_source=lambda _: "show", get_channel_value=lambda c: c - 510)
        self.assertEqual(frames.sample_pixels(universe, [route]), {"beacon": [0, 1, 2]})
        with self.assertRaises(ValueError):
            frames.read_inventory_routes(rows + [{**rows[0], "id": "overlap"}])

    def test_unmapped_lights_use_no_sacn_channels(self):
        self.assertEqual(frames.read_inventory_routes([
            {"id": "old", "transport": "beacon", "mapped": False},
            {"id": "wifi", "transport": "ha", "mapped": False},
        ]), [])

    def test_receiver_listener_spans_every_channel_and_is_shared_across_reloads(self):
        registrations, wakes = [], []

        class Universe:
            def register_channel_listener(self, channels, callback):
                registrations.append((channels, callback))

        universe = Universe()
        stop = frames.listen_universe(universe, lambda: wakes.append("first"))
        channels, receive = registrations[0]
        self.assertEqual(channels, list(range(1, 513)))
        receive("sACN")
        stop()
        receive("sACN")
        stop = frames.listen_universe(universe, lambda: wakes.append("again"))
        receive("sACN")
        stop()
        self.assertEqual(wakes, ["first", "again"])
        self.assertEqual(len(registrations), 1)


class WifiDispatchTests(unittest.IsolatedAsyncioTestCase):
    async def test_newest_wins_and_release_drops_pending_without_sending_black(self):
        started, release = asyncio.Event(), asyncio.Event()
        writes = []

        async def call(service, data):
            writes.append((service, data))
            started.set()
            await release.wait()

        loop = asyncio.get_running_loop()
        output = frames.LightDispatcher(asyncio.create_task, call, loop.time, interval=0.001)
        output.offer({"light.a": [0, 90, 45], "light.b": [255, 0, 0]})
        await started.wait()
        output.offer({"light.a": [0, 10, 0], "light.b": [0, 0, 0]})
        output.offer({"light.a": [0, 50, 0], "light.c": [0, 0, 0]})
        release.set()
        await output.task
        self.assertEqual(writes, [
            ("turn_on", {"entity_id": "light.a", "rgb_color": (0, 255, 128), "brightness": 90}),
            ("turn_on", {"entity_id": "light.a", "rgb_color": (0, 255, 0), "brightness": 50}),
            ("turn_off", {"entity_id": "light.c"}),
        ])
        output.offer({"light.a": [0, 50, 0], "light.c": [0, 0, 0]})
        self.assertIsNone(output.task)
        output.offer({})
        self.assertIsNone(output.task)
        output.offer({"light.renamed": [0, 50, 0]})
        await output.task
        self.assertEqual(writes[-1][1]["entity_id"], "light.renamed")
