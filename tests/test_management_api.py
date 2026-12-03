import http.client
import json
from pathlib import Path
import sys
from types import SimpleNamespace
import threading
import unittest
from unittest.mock import Mock


sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "bridge-patch"))
from tuya_beacon_bridge.management import BridgeHTTPServer


class ManagementAPITests(unittest.TestCase):
    def setUp(self):
        self.bridge = Mock()
        self.bridge.config = SimpleNamespace(api_token="test-only-secret", controller_index=0)
        self.bridge.inventory.snapshot.return_value = {"revision": 0, "lamps": []}
        self.server = BridgeHTTPServer(("127.0.0.1", 0), self.bridge)
        self.thread = threading.Thread(target=self.server.serve_forever)
        self.thread.start()
        self.addCleanup(self.thread.join)
        self.addCleanup(self.server.server_close)
        self.addCleanup(self.server.shutdown)

    def request(self, method, path, body=None, token="test-only-secret"):
        conn = http.client.HTTPConnection(*self.server.server_address, timeout=3)
        try:
            conn.request(method, path, body=None if body is None else json.dumps(body),
                         headers={"Authorization": "Bearer " + token})
            res = conn.getresponse()
            return res.status, json.load(res)
        finally:
            conn.close()

    def test_requires_auth_before_reading_inventory_or_identifying(self):
        self.assertEqual(self.request("GET", "/v1/inventory", token="bad")[0], 401)
        self.assertEqual(self.request("POST", "/v1/identify", {}, "bad")[0], 401)
        self.bridge.inventory.identify.assert_not_called()
        self.assertEqual(self.request("GET", "/v1/inventory"), (200, {"ok": True, "revision": 0, "lamps": []}))

    def test_upsert_failure_does_not_echo_submitted_secrets(self):
        self.bridge.inventory.apply.side_effect = ValueError("oops private-local-key")
        status, data = self.request("POST", "/v1/inventory", {"op": "upsert"})
        self.assertEqual(status, 400)
        self.assertNotIn("private", str(data))

    def test_identify_and_status_preserve_legacy_api(self):
        self.bridge.inventory.identify.return_value = {"ok": True}
        self.assertEqual(self.request("POST", "/v1/identify", {"id": "p1"})[0], 200)
        self.bridge.inventory.identify.assert_called_once_with({"id": "p1"})
        self.bridge.status.return_value = {"ok": True, "ready": True}
        self.assertTrue(self.request("GET", "/v1/status")[1]["ready"])
