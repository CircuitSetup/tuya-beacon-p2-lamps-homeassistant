"""Run with the base bridge's app directory on PYTHONPATH to exercise the HA package."""
import importlib.util
import json
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

BASE = importlib.util.find_spec("tuya_beacon_bridge")


@unittest.skipUnless(BASE, "requires the upstream bridge package from the HA add-on")
class PackagedBridgeTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        path = Path(__file__).resolve().parents[1] / "bridge-patch" / "bridge.py"
        spec = importlib.util.spec_from_file_location("tuya_beacon_bridge.fork_bridge", path)
        cls.module = importlib.util.module_from_spec(spec)
        sys.modules[spec.name] = cls.module
        spec.loader.exec_module(cls.module)

    def test_repeat_count_validation(self):
        options = {"target_mac": "00:00:00:00:00:00", "local_key": "0123456789abcdef",
                   "api_token": "test-token".ljust(24, "-")}
        config = self.module.BridgeConfig.from_options
        self.assertEqual(config(options).repeat_count, 2)
        for invalid in (0, 6, True, 1.5):
            with self.subTest(invalid=invalid), self.assertRaises(ValueError):
                config({**options, "repeat_count": invalid})
        with tempfile.TemporaryDirectory() as directory:
            for count in (1, 2, 5):
                settings = config({**options, "repeat_count": count}, Path(directory))
                bridge = self.module.TuyaBeaconBridge(settings)
                with patch.object(bridge, "_emit_datapoint_once", side_effect=range(count)) as emit:
                    self.assertEqual(bridge._emit_datapoint(b""), count - 1)
                    self.assertEqual(emit.call_count, count)

    def test_group_uses_provisioned_address_credentials_and_its_own_counter(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            config = self.module.BridgeConfig.from_options({
                "target_mac": "00:00:00:00:00:00", "local_key": "0123456789abcdef",
                "api_token": "t" * 24, "control_enabled": True, "repeat_count": 1,
            }, root)
            bridge = self.module.TuyaBeaconBridge(config)
            bridge._beacon_key, bridge._target_node_id = bytes(16), 3
            bridge.targets_path = root / "targets.json"
            profile = {"address": "FF02", "source_id": "7FFB", "members": ["a", "b"],
                       "local_key": "p" * 16, "beacon_key": "55" * 16, "verified": []}
            path = root / "groups.json"
            path.write_text(json.dumps({"test": profile}))
            request = {"group": "test", "members": ["a", "b"], "raw_dps": "011100"}
            self.assertEqual(bridge.status()["groups"], {"test": {"members": ["a", "b"], "verified": []}})
            with self.assertRaises(ValueError):
                bridge.command(request)
            with patch.object(self.module, "build_p2_frame", wraps=self.module.build_p2_frame) as build, \
                 patch.object(bridge.advertiser, "emit") as emit:
                self.assertTrue(bridge.command({**request, "pilot": True})["ok"])
                profile["verified"] = ["blackout"]
                path.write_text(json.dumps({"test": profile}))
                self.assertTrue(bridge.command(request)["ok"])
                self.assertEqual(emit.call_count, 2)
                self.assertEqual(bridge.status()["completed_group_commands"], {"test": 2})
                self.assertEqual([c.kwargs["sequence"] for c in build.call_args_list], [0, 1])
                arguments = build.call_args.kwargs
                self.assertEqual(arguments["destination_id"], 0xff02)
                self.assertEqual(arguments["source_id"], 0x7ffb)
                self.assertEqual(arguments["local_key"], b"p" * 16)
                self.assertEqual(arguments["beacon_key"], b"\x55" * 16)
                with self.assertRaises(ValueError):
                    bridge.command({**request, "members": ["a"]})
                with self.assertRaises(ValueError):
                    bridge.command({**request, "raw_dps": "0111010241010b0400f06464"})
                profile["address"] = "FFFF"
                path.write_text(json.dumps({"test": profile}))
                with self.assertRaises(ValueError):
                    bridge.command({**request, "pilot": True})
                self.assertEqual(emit.call_count, 2)
