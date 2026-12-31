import os
import unittest
from cryptography.fernet import Fernet
from app.config import load_config

class TestConfig(unittest.TestCase):
    def test_legacy_dry_run_does_not_disable_provisioning(self):
        keys = {
            "BOT_TOKEN": "123456:TEST_TOKEN",
            "ADMIN_IDS": "123456789",
            "VPNUI_BASE_URL": "https://panel.example.com:2053",
            "VPNUI_USERNAME": "admin",
            "VPNUI_PASSWORD": "not-a-real-password",
            # Explicitly isolate legacy VPN-UI config from PANEL_* values in the
            # host .env; otherwise a server configured for Sanaei changes this test.
            "PANEL_TYPE": "vpn_ui",
            "PANEL_BASE_URL": "https://panel.example.com:2053",
            "PANEL_USERNAME": "admin",
            "PANEL_PASSWORD": "not-a-real-password",
            "PANEL_NATIVE_ONLY": "false",
            "APP_ENCRYPTION_KEY": Fernet.generate_key().decode(),
            "PANEL_API_TOKEN_ENC": "",
            "DRY_RUN": "true",
        }
        old = {key: os.environ.get(key) for key in keys}
        try:
            os.environ.update(keys)
            cfg = load_config()
            self.assertFalse(cfg.dry_run)
            self.assertTrue(cfg.verify_tls)
        finally:
            for key, value in old.items():
                if value is None:
                    os.environ.pop(key, None)
                else:
                    os.environ[key] = value


    def test_generic_panel_environment_selects_sanaei(self):
        keys = {
            "BOT_TOKEN": "123456:TEST_TOKEN",
            "ADMIN_IDS": "123456789",
            "PANEL_TYPE": "sanaei",
            "PANEL_BASE_URL": "https://sanaei.example.com",
            "PANEL_USERNAME": "admin",
            "PANEL_PASSWORD": "not-a-real-password",
            "APP_ENCRYPTION_KEY": Fernet.generate_key().decode(),
            "PANEL_API_TOKEN_ENC": "",
        }
        old = {key: os.environ.get(key) for key in keys}
        try:
            os.environ.update(keys)
            cfg = load_config()
            self.assertEqual(cfg.panel_type, "sanaei")
            self.assertEqual(cfg.panel_base_url, "https://sanaei.example.com")
        finally:
            for key, value in old.items():
                if value is None:
                    os.environ.pop(key, None)
                else:
                    os.environ[key] = value


    def test_bearer_token_is_rejected_for_alireza_xui(self):
        key = Fernet.generate_key()
        values = {
            "BOT_TOKEN": "123456:TEST_TOKEN",
            "ADMIN_IDS": "123456789",
            "PANEL_TYPE": "alireza_xui",
            "PANEL_BASE_URL": "https://xui.example.com",
            "PANEL_USERNAME": "",
            "PANEL_PASSWORD": "",
            "PANEL_API_TOKEN_ENC": Fernet(key).encrypt(b"wrong-panel-token").decode(),
            "APP_ENCRYPTION_KEY": key.decode(),
        }
        old = {name: os.environ.get(name) for name in values}
        try:
            os.environ.update(values)
            with self.assertRaisesRegex(RuntimeError, "فقط برای اتصال Sanaei و 3X-UI"):
                load_config()
        finally:
            for name, value in old.items():
                if value is None:
                    os.environ.pop(name, None)
                else:
                    os.environ[name] = value

    def test_3x_ui_accepts_encrypted_bearer_token_without_password(self):
        key = Fernet.generate_key()
        encrypted = Fernet(key).encrypt(b"test-3x-ui-token").decode()
        values = {
            "BOT_TOKEN": "123456:TEST_TOKEN",
            "ADMIN_IDS": "123456789",
            "PANEL_TYPE": "3x_ui",
            "PANEL_BASE_URL": "https://3x-ui.example.com/base",
            "PANEL_USERNAME": "",
            "PANEL_PASSWORD": "",
            "PANEL_API_TOKEN_ENC": encrypted,
            "APP_ENCRYPTION_KEY": key.decode(),
        }
        old = {name: os.environ.get(name) for name in values}
        try:
            os.environ.update(values)
            cfg = load_config()
            self.assertEqual(cfg.panel_api_token, "test-3x-ui-token")
            self.assertEqual(cfg.panel_username, "")
            self.assertEqual(cfg.panel_password, "")
        finally:
            for name, value in old.items():
                if value is None:
                    os.environ.pop(name, None)
                else:
                    os.environ[name] = value

    def test_sanaei_accepts_encrypted_bearer_token_without_password(self):
        from cryptography.fernet import Fernet
        key = Fernet.generate_key()
        encrypted = Fernet(key).encrypt(b"test-sanaei-token").decode()
        values = {
            "BOT_TOKEN": "123456:TEST_TOKEN",
            "ADMIN_IDS": "123456789",
            "PANEL_TYPE": "sanaei",
            "PANEL_BASE_URL": "https://sanaei.example.com/base",
            "PANEL_USERNAME": "",
            "PANEL_PASSWORD": "",
            "PANEL_API_TOKEN_ENC": encrypted,
            "APP_ENCRYPTION_KEY": key.decode(),
        }
        old = {name: os.environ.get(name) for name in values}
        try:
            os.environ.update(values)
            cfg = load_config()
            self.assertEqual(cfg.panel_api_token, "test-sanaei-token")
            self.assertEqual(cfg.panel_username, "")
            self.assertEqual(cfg.panel_password, "")
        finally:
            for name, value in old.items():
                if value is None:
                    os.environ.pop(name, None)
                else:
                    os.environ[name] = value


if __name__ == "__main__":
    unittest.main()
