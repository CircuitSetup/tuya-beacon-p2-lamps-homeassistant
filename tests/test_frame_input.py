import asyncio
import sys
import unittest
from pathlib import Path
from types import SimpleNamespace

sys.path.insert(0, str(Path(__file__).resolve().parents[1] /
                       "homeassistant/custom_components/xlights_beacon"))
from frames import FramePublisher, find_universe, read_routes, sample_pixels


def row(number, start):
    return {"entity_id": [f"light.fixture{number}", f"light.bulb{number}"],
            "variables": {"beacon_id": f"pathlight{number}", "start_channel": start}}


class InputTests(unittest.TestCase):
    def test_shared_table_skips_wifi_and_reads_one_based_complete_received_pixels(self):
        routes = read_routes([row(1, 1), {"variables": {"interval_ms": 250}}, row(2, 7)])
        received = {}
        universe = SimpleNamespace(get_channel_source=received.get, get_channel_value=lambda c: levels[c])
        levels = {1: 0, 2: 0, 3: 0, 7: 10, 8: 71, 9: 224}
        self.assertEqual(sample_pixels(universe, routes), {})
        received.update(dict.fromkeys([1, 2, 3, 7, 8], "xLights"))
        self.assertEqual(sample_pixels(universe, routes), {"pathlight1": [0, 0, 0]})
        received[9] = "xLights"
        self.assertEqual(sample_pixels(universe, routes),
                         {"pathlight1": [0, 0, 0], "pathlight2": [10, 71, 224]})
        received.clear()
        self.assertEqual(sample_pixels(universe, routes), {})

    def test_bad_or_overlapping_routes_are_rejected(self):
        for rows in ([row(1, 511)], [row(1, 5), row(2, 7)], [row(1, 1), row(1, 7)],
                     [{"variables": {"beacon_id": "missing_channel"}}]):
            with self.assertRaises(ValueError):
                read_routes(rows)

    def test_only_one_matching_sacn_universe_can_claim_the_route(self):
        sacn = SimpleNamespace(sacn_universe=1)
        entries = {"_old_entries": [], "first": {"universes": {0: SimpleNamespace(), 1: sacn}}}
        self.assertIs(find_universe(entries, 1), sacn)
        self.assertIsNone(find_universe(entries, 2))
        entries["other"] = {"universes": {1: SimpleNamespace(sacn_universe=1)}}
        self.assertIsNone(find_universe(entries, 1))


class PublishTests(unittest.IsolatedAsyncioTestCase):
    async def test_busy_publish_replaces_intermediate_frames_and_delivers_release(self):
        started, release = asyncio.Event(), asyncio.Event()
        sent = []

        async def publish(session, stream, pixels):
            started.set()
            await release.wait()
            sent.append(pixels)

        pump = FramePublisher(asyncio.create_task, publish, lambda: 0)
        def frame(level):
            return ("service", "stream", {"lamp": [level, 0, 0]})
        pump.offer(frame(40))
        await started.wait()
        for level in (20, 70, 100):
            pump.offer(frame(level))
        release.set()
        await pump.task
        self.assertEqual(sent, [frame(40)[2], frame(100)[2]])
        pump.offer(frame(100))
        self.assertIsNone(pump.task)
        pump.offer(("service", "new", {}))
        await pump.task
        self.assertEqual(sent[-1], {})

    async def test_publish_failure_retries_latest_and_reconnect_refreshes_static_color(self):
        now, sent = [0], []
        async def publish(session, stream, pixels):
            if not now[0]:
                raise OSError("MQTT unavailable")
            sent.append(pixels)
        pump = FramePublisher(asyncio.create_task, publish, lambda: now[0])
        a = ("service", "stream", {"lamp": [0, 0, 0]})
        b = ("service", "stream", {"lamp": [0, 0, 1]})
        pump.offer(a)
        with self.assertLogs("frames", "WARNING"):
            await pump.task
        pump.offer(b)
        self.assertIsNone(pump.task)
        now[0] = 1
        pump.offer(b)
        await pump.task
        now[0] += 2
        pump.offer(b)
        await pump.task
        pump.offer(None)
        pump.offer(b)
        await pump.task
        self.assertEqual(sent, [b[2]] * 3)
