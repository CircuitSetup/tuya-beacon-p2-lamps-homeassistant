import sys
import unittest
from pathlib import Path
from unittest.mock import AsyncMock

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "homeassistant/custom_components/xlights_beacon"))
from supervisor import async_local_app_token


class LocalConnectionTest(unittest.IsolatedAsyncioTestCase):
    async def test_only_installed_local_origin_can_use_existing_token(self):
        options = AsyncMock(return_value={"api_token": "test-management-value", "listen_port": 8200})
        for origin in ("http://remote.example:8200", "https://127.0.0.1:8200", "http://127.0.0.1:8099"):
            self.assertIsNone(await async_local_app_token(None, origin, options))
        self.assertEqual(await async_local_app_token(None, "http://127.0.0.1:8200", options),
                         "test-management-value")
        self.assertEqual(options.await_count, 2)

    async def test_unconfigured_install_requires_manual_entry(self):
        for fields in ({}, {"api_token": "", "listen_port": 8099}, {"api_token": "secret", "listen_port": "bad"}):
            self.assertIsNone(await async_local_app_token(None, "http://127.0.0.1:8099", AsyncMock(return_value=fields)))
