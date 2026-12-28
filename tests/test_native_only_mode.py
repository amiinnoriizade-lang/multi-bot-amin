import asyncio
import os
import tempfile
import unittest
from types import SimpleNamespace

from cryptography.fernet import Fernet

from app.panels.factory import create_panel_client
from app.vpnui import VPNUIError
from app.multi_vpnui import list_all_inbounds


class TestNativeOnlyMode(unittest.TestCase):
    def test_factory_returns_fail_closed_client_without_legacy_credentials(self):
        old = os.environ.get("PANEL_NATIVE_ONLY")
        os.environ["PANEL_NATIVE_ONLY"] = "true"
        try:
            client = create_panel_client(SimpleNamespace())
            with self.assertRaisesRegex(VPNUIError, "اتصال VPN-UI/X-UI ندارد"):
                asyncio.run(client.list_inbounds())
            asyncio.run(client.close())
        finally:
            if old is None:
                os.environ.pop("PANEL_NATIVE_ONLY", None)
            else:
                os.environ["PANEL_NATIVE_ONLY"] = old

    def test_native_only_inbound_discovery_does_not_call_empty_legacy_url(self):
        fd, path = tempfile.mkstemp(suffix=".sqlite3")
        os.close(fd)
        try:
            cfg = SimpleNamespace(
                panel_base_url="", panel_username="", panel_password="",
                verify_tls=True, dry_run=False, database_path=path,
                encryption_key=Fernet.generate_key().decode(),
            )
            self.assertEqual(asyncio.run(list_all_inbounds(cfg)), [])
        finally:
            os.unlink(path)


if __name__ == "__main__":
    unittest.main()
