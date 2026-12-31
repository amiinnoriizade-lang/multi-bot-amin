import unittest

from app.panels.factory import create_vpnui_client
from app.panels.xui import SanaeiClient, ThreeXUIClient, AlirezaXUIClient
from app.vpnui import VPNUIClient


class TestTypedXUIFactory(unittest.TestCase):
    def test_each_supported_xui_family_constructs_its_own_driver(self):
        cases = {
            "vpn_ui": VPNUIClient,
            "sanaei": SanaeiClient,
            "3x_ui": ThreeXUIClient,
            "alireza_xui": AlirezaXUIClient,
        }
        for panel_type, expected in cases.items():
            with self.subTest(panel_type=panel_type):
                client = create_vpnui_client(
                    panel_type, "https://panel.example", "api-user", "secret", True, False
                )
                self.assertIsInstance(client, expected)

    def test_factory_passes_bearer_token_to_sanaei_client(self):
        client = create_vpnui_client(
            "sanaei", "https://panel.example", "", "", True, False,
            api_token="bearer-secret",
        )
        self.assertIsInstance(client, SanaeiClient)
        self.assertEqual(client.api_token, "bearer-secret")
        self.assertTrue(client._logged_in)
        self.assertEqual(client.http.headers["Authorization"], "Bearer bearer-secret")
        import asyncio
        asyncio.run(client.close())

    def test_factory_passes_bearer_token_to_3x_ui_client(self):
        client = create_vpnui_client(
            "3x_ui", "https://panel.example", "", "", True, False,
            api_token="3x-bearer-secret",
        )
        self.assertIsInstance(client, ThreeXUIClient)
        self.assertEqual(client.api_token, "3x-bearer-secret")
        self.assertEqual(client.http.headers["Authorization"], "Bearer 3x-bearer-secret")
        import asyncio
        asyncio.run(client.close())

    def test_factory_rejects_bearer_token_for_alireza_xui(self):
        with self.assertRaisesRegex(RuntimeError, "فقط برای Sanaei و 3X-UI"):
            create_vpnui_client(
                "alireza_xui", "https://panel.example", "", "", True, False,
                api_token="wrong-panel-token",
            )

    def test_unimplemented_panel_type_fails_closed(self):
        with self.assertRaisesRegex(RuntimeError, "درایور عملیاتی ندارد"):
            create_vpnui_client("marzban", "https://panel.example", "api-user", "secret")


if __name__ == "__main__":
    unittest.main()
