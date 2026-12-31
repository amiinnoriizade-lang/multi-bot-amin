import unittest
from types import SimpleNamespace
from app.panels.registry import PANEL_REGISTRY, get_panel_spec
from app.panels.factory import create_panel_client
from app.panels.xui import SanaeiClient, ThreeXUIClient, AlirezaXUIClient
from app.vpnui import VPNUIError, VPNUIClient

class TestPanelRegistry(unittest.TestCase):
    def test_registry_contains_expected_panels(self):
        for key in ("vpn_ui", "sanaei", "3x_ui", "alireza_xui", "pasarguard", "marzban", "marzneshin", "hiddify", "remnawave", "s_ui", "rebecca", "wgdashboard", "mikrotik", "ibsng"):
            self.assertIn(key, PANEL_REGISTRY)

    def test_xui_forks_use_separate_driver_classes(self):
        self.assertTrue(issubclass(SanaeiClient, VPNUIClient))
        self.assertTrue(issubclass(ThreeXUIClient, VPNUIClient))
        self.assertTrue(issubclass(AlirezaXUIClient, VPNUIClient))

    def test_factory_builds_vpnui_driver(self):
        cfg = SimpleNamespace(panel_type="vpn_ui", panel_base_url="https://panel.example", panel_username="u", panel_password="p", verify_tls=True, dry_run=False)
        self.assertIsInstance(create_panel_client(cfg), VPNUIClient)

    def test_installed_native_adapters_are_marked_implemented(self):
        for key in ("pasarguard", "marzban", "marzneshin", "remnawave"):
            spec = get_panel_spec(key)
            self.assertEqual(spec.status, "api_client", key)
            self.assertEqual(spec.driver, "native", key)

    def test_planned_panel_fails_closed(self):
        cfg = SimpleNamespace(panel_type="pasarguard", panel_base_url="https://panel.example", panel_username="u", panel_password="p", verify_tls=True, dry_run=False)
        with self.assertRaises(VPNUIError):
            create_panel_client(cfg)

    def test_unknown_panel_is_rejected(self):
        with self.assertRaises(ValueError):
            get_panel_spec("not-a-panel")

if __name__ == "__main__":
    unittest.main()
