import json
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "mqtt"))
from settings import read_config


class AppSettingsTests(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.root = Path(directory.name)

    def test_keeps_legacy_config_and_never_calls_supervisor(self):
        cfg = {"host": "broker", "lamps": {"one": {"target": None}}}
        (self.root / "mqtt.json").write_text(json.dumps(cfg))
        with patch("settings.broker_service", side_effect=AssertionError):
            self.assertEqual(read_config(self.root), cfg)

    def test_auto_broker_uses_supervisor_credentials_once_and_starts_empty(self):
        (self.root / "options.json").write_text("{}")
        with patch("settings.broker_service", return_value={
                "host": "broker", "port": 1883, "username": "user", "password": "test"}):
            config = read_config(self.root)
        self.assertEqual(config, {"host": "broker", "port": 1883, "user": "user", "password": "test",
                                  "bridge_url": "http://127.0.0.1:8099/v1/command", "lamps": {}})

    def test_explicit_broker_works_with_external_mosquitto(self):
        (self.root / "options.json").write_text(json.dumps({
            "mqtt_host": "other", "mqtt_port": 1884, "mqtt_username": "user", "mqtt_password": "test"}))
        with patch("settings.broker_service", side_effect=AssertionError):
            self.assertEqual(read_config(self.root)["port"], 1884)
