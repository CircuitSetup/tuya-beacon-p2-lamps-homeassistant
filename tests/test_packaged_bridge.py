"""Run with the base bridge's app directory on PYTHONPATH to exercise the HA package."""
import importlib.util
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
