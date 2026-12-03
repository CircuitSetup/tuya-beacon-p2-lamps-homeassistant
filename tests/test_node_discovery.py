from pathlib import Path
import struct
import sys
import unittest
from unittest.mock import AsyncMock, patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "bridge-patch"))
from tuya_beacon_bridge.node_discovery import Candidate, NodeDiscovery, routing_header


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

    def test_retains_completed_result_for_matching_session_for_two_minutes(self):
        scanner = NodeDiscovery(1)
        with patch("tuya_beacon_bridge.node_discovery.threading.Thread"), patch("tuya_beacon_bridge.node_discovery.time.monotonic", return_value=0):
            session = scanner.request({"action": "start"})["session"]
        check = {"action": "check", "session": session}

        scanner.candidate.offer((100, 12, 52))
        scanner.candidate.offer((100, 12, 53))
        with patch("tuya_beacon_bridge.node_discovery.time.monotonic", return_value=164.9):
            self.assertEqual(scanner.request(check), {"state": "found", "node_id": 12})
            self.assertEqual(scanner.request({**check, "session": "different"}), {"state": "expired"})
        scanner.candidate.offer((101, 13, 1))
        with patch("tuya_beacon_bridge.node_discovery.time.monotonic", return_value=164.9):
            self.assertEqual(scanner.request(check), {"state": "ambiguous"})
        with patch("tuya_beacon_bridge.node_discovery.time.monotonic", return_value=165):
            self.assertEqual(scanner.request(check), {"state": "expired"})

    def test_empty_scan_expires_at_the_end_of_observation(self):
        scanner = NodeDiscovery(1)
        with patch("tuya_beacon_bridge.node_discovery.threading.Thread"), patch("tuya_beacon_bridge.node_discovery.time.monotonic", return_value=0):
            session = scanner.request({"action": "start"})["session"]
        check = {"action": "check", "session": session}
        with patch("tuya_beacon_bridge.node_discovery.time.monotonic", return_value=44.9):
            self.assertEqual(scanner.request(check), {"state": "listening"})
        with patch("tuya_beacon_bridge.node_discovery.time.monotonic", return_value=45):
            self.assertEqual(scanner.request(check), {"state": "expired"})

    def test_packet_returned_at_the_deadline_cannot_confirm_a_candidate(self):
        scanner = NodeDiscovery(1)
        scanner.session = "current"
        scanner.until = 45
        scanner.candidate.offer((100, 12, 52))
        with patch("tuya_beacon_bridge.node_discovery.socket") as sockets, \
                patch("tuya_beacon_bridge.node_discovery.time.monotonic", side_effect=[44.9, 45, 45]):
            sockets.socket.return_value.__enter__.return_value.recv.return_value = found(1, 100, 12, 53)
            scanner._headers("current")
        self.assertEqual(scanner.candidate.result(), {"state": "listening"})


class ScanSessionTests(unittest.IsolatedAsyncioTestCase):
    async def test_only_stops_discovery_started_by_this_client(self):
        from tuya_beacon_bridge.node_discovery import scan_session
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
