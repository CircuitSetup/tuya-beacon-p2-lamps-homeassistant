from pathlib import Path
import struct
import sys
import unittest
from unittest.mock import AsyncMock

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "bridge-patch"))
from node_discovery import Candidate, routing_header


def found(adapter, source, node, sequence):
    header = bytes([11]) + struct.pack(">HHH", source, node, sequence) + bytes([5])
    ad = bytes([27, 3]) + header + bytes(18)
    body = struct.pack("<6sBbIH", bytes(6), 0, -50, 0, len(ad)) + ad
    return struct.pack("<HHH", 0x12, adapter, len(body)) + body


class NodeDiscoveryTests(unittest.TestCase):
    def test_returns_only_public_routing_header_for_selected_adapter(self):
        event = found(1, 100, 12, 52)
        self.assertEqual(routing_header(event, 1), (100, 12, 52))
        for invalid in (event[:-1], b"", found(1, 100, 0xff01, 52), found(2, 100, 12, 52)):
            self.assertIsNone(routing_header(invalid, 1))

    def test_duplicate_advertisements_never_confirm_a_node_and_overlap_is_ambiguous(self):
        c = Candidate()
        c.offer((100, 12, 52))
        c.offer((100, 12, 52))
        self.assertEqual(c.result(), {"state": "listening"})
        c.offer((100, 12, 53))
        self.assertEqual(c.result(), {"state": "found", "node_id": 12})
        c.offer((101, 13, 1))
        self.assertEqual(c.result(), {"state": "ambiguous"})


class ScanSessionTests(unittest.IsolatedAsyncioTestCase):
    async def test_only_stops_discovery_started_by_this_client(self):
        from node_discovery import scan_session
        calls = []
        async def call(method):
            calls.append(method)
            return method != "StartDiscovery"
        async with scan_session(call):
            pass
        self.assertEqual(calls, ["StartDiscovery"])
        successful = AsyncMock(return_value=True)
        async with scan_session(successful):
            pass
        self.assertEqual([args.args[0] for args in successful.await_args_list], ["StartDiscovery", "StopDiscovery"])
