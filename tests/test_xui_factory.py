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

    def test_unimplemented_panel_type_fails_closed(self):
        with self.assertRaisesRegex(RuntimeError, "درایور عملیاتی ندارد"):
            create_vpnui_client("marzban", "https://panel.example", "api-user", "secret")


if __name__ == "__main__":
    unittest.main()
