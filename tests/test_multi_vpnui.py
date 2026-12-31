import asyncio
import os
import sqlite3
import tempfile
import unittest
from types import SimpleNamespace
from unittest.mock import patch

from cryptography.fernet import Fernet
from app.multi_vpnui import (
    save_panel, list_panels, set_panel_enabled, delete_panel,
    list_all_inbounds, panel_client, existing_usernames_for_route, panel_client_for_account,
)
from app.security import SecretBox


class TestMultiVPNUIRegistry(unittest.TestCase):
    def setUp(self):
        fd, self.path = tempfile.mkstemp(suffix=".sqlite3")
        os.close(fd)
        self.key = Fernet.generate_key().decode()

    def tearDown(self):
        os.unlink(self.path)

    def test_credentials_are_encrypted_and_duplicate_inbounds_are_allowed_across_panels(self):
        first = save_panel(
            self.path, self.key, name="Node A", base_url="https://vpn-a.example.com",
            username="api-user", password="super-secret", verify_tls=True, inbound_ids=[4, 5], panel_type="sanaei",
        )
        second = save_panel(
            self.path, self.key, name="Node B", base_url="https://vpn-b.example.com",
            username="api-user", password="another-secret", verify_tls=True, inbound_ids=[5, 8], panel_type="3x_ui",
        )
        rows = list_panels(self.path)
        self.assertEqual([row["id"] for row in rows], [first, second])
        self.assertEqual([row["panel_type"] for row in rows], ["sanaei", "3x_ui"])
        self.assertNotIn("super-secret", str(rows))
        self.assertNotIn("another-secret", str(rows))

    def test_sanaei_registry_encrypts_bearer_token_and_constructs_token_client(self):
        pid = save_panel(
            self.path, self.key, name="Token Sanaei", base_url="https://sanaei-token.example",
            api_token="sanaei-private-token", verify_tls=True, inbound_ids=[9], panel_type="sanaei",
        )
        rows = list_panels(self.path)
        self.assertNotIn("sanaei-private-token", str(rows))
        with sqlite3.connect(self.path) as db:
            encrypted = db.execute("SELECT api_token_enc,password_enc,username FROM vpnui_panels WHERE id=?", (pid,)).fetchone()
        self.assertNotEqual(encrypted[0], "sanaei-private-token")
        self.assertEqual(SecretBox(self.key).dec(encrypted[0]), "sanaei-private-token")
        self.assertEqual(encrypted[1], "")
        self.assertEqual(encrypted[2], "")
        cfg = SimpleNamespace(
            database_path=self.path, encryption_key=self.key,
            panel_base_url="", panel_username="", panel_password="",
            verify_tls=True, dry_run=False,
        )
        fake = object()
        with patch("app.panels.factory.create_vpnui_client", return_value=fake) as factory:
            self.assertIs(panel_client(cfg, panel_id=pid), fake)
        factory.assert_called_once_with(
            "sanaei", "https://sanaei-token.example", "", "", True, False,
            api_token="sanaei-private-token",
        )

    def test_legacy_registry_schema_gets_additive_token_column(self):
        with sqlite3.connect(self.path) as db:
            db.execute("""CREATE TABLE vpnui_panels(
                id INTEGER PRIMARY KEY AUTOINCREMENT, name TEXT NOT NULL UNIQUE COLLATE NOCASE,
                base_url TEXT NOT NULL, username TEXT NOT NULL, password_enc TEXT NOT NULL,
                verify_tls INTEGER NOT NULL DEFAULT 1, enabled INTEGER NOT NULL DEFAULT 1,
                inbound_ids_json TEXT NOT NULL DEFAULT '[]',
                created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
                updated_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
                panel_type TEXT NOT NULL DEFAULT 'vpn_ui'
            )""")
            db.execute("""INSERT INTO vpnui_panels(name,base_url,username,password_enc,panel_type)
                VALUES('Old Sanaei','https://old.example','api','encrypted-password','sanaei')""")
        rows = list_panels(self.path)
        self.assertEqual(rows[0]["name"], "Old Sanaei")
        with sqlite3.connect(self.path) as db:
            columns = {row[1] for row in db.execute("PRAGMA table_info(vpnui_panels)")}
            token_value = db.execute("SELECT api_token_enc FROM vpnui_panels").fetchone()[0]
        self.assertIn("api_token_enc", columns)
        self.assertEqual(token_value, "")

    def test_alireza_xui_registry_rejects_bearer_token(self):
        with self.assertRaisesRegex(ValueError, "فقط برای Sanaei"):
            save_panel(
                self.path, self.key, name="Wrong token type", base_url="https://xui.example",
                username="", password="", api_token="not-for-xui", verify_tls=True,
                inbound_ids=[1], panel_type="alireza_xui",
            )

    def test_3x_ui_registry_encrypts_bearer_token_and_constructs_token_client(self):
        pid = save_panel(
            self.path, self.key, name="Token 3X-UI", base_url="https://3x-token.example",
            api_token="3x-private-token", verify_tls=True, inbound_ids=[12], panel_type="3x_ui",
        )
        self.assertNotIn("3x-private-token", str(list_panels(self.path)))
        with sqlite3.connect(self.path) as db:
            encrypted = db.execute("SELECT api_token_enc,password_enc FROM vpnui_panels WHERE id=?", (pid,)).fetchone()
        self.assertEqual(SecretBox(self.key).dec(encrypted[0]), "3x-private-token")
        self.assertEqual(encrypted[1], "")
        cfg = SimpleNamespace(
            database_path=self.path, encryption_key=self.key, panel_base_url="",
            panel_username="", panel_password="", verify_tls=True, dry_run=False,
        )
        with patch("app.panels.factory.create_vpnui_client", return_value=object()) as factory:
            panel_client(cfg, panel_id=pid)
        factory.assert_called_once_with("3x_ui", "https://3x-token.example", "", "", True, False, api_token="3x-private-token")

    def test_inbound_lookup_without_panel_id_fails_closed_when_ids_overlap(self):
        save_panel(
            self.path, self.key, name="Node A", base_url="https://vpn-a.example.com",
            username="api-user", password="secret-a", verify_tls=True, inbound_ids=[4],
        )
        save_panel(
            self.path, self.key, name="Node B", base_url="https://vpn-b.example.com",
            username="api-user", password="secret-b", verify_tls=True, inbound_ids=[4],
        )
        cfg = SimpleNamespace(
            database_path=self.path, encryption_key=self.key,
            panel_base_url="", panel_username="", panel_password="",
            verify_tls=True, dry_run=False,
        )
        with self.assertRaisesRegex(ValueError, "بیش از یک پنل"):
            panel_client(cfg, inbound_id=4)

    def test_panel_client_uses_the_registered_driver_type(self):
        pid = save_panel(
            self.path, self.key, name="Sanaei", base_url="https://sanaei.example",
            username="api", password="secret", verify_tls=True, inbound_ids=[4],
            panel_type="sanaei",
        )
        cfg = SimpleNamespace(
            database_path=self.path, encryption_key=self.key,
            panel_base_url="https://legacy.example", panel_username="legacy-user",
            panel_password="legacy-secret", verify_tls=True, dry_run=False,
        )
        fake = object()
        with patch("app.panels.factory.create_vpnui_client", return_value=fake) as factory:
            self.assertIs(panel_client(cfg, panel_id=pid), fake)
        factory.assert_called_once_with("sanaei", "https://sanaei.example", "api", "secret", True, False, api_token="")

    def test_explicit_missing_panel_never_falls_back_to_legacy_credentials(self):
        cfg = SimpleNamespace(
            database_path=self.path, encryption_key=self.key,
            panel_base_url="https://legacy.example", panel_username="legacy-user",
            panel_password="legacy-secret", verify_tls=True, dry_run=False,
        )
        with self.assertRaisesRegex(ValueError, "پیدا نشد"):
            panel_client(cfg, panel_id=999)

    def test_list_all_inbounds_preserves_duplicate_numeric_ids_with_panel_identity(self):
        first = save_panel(
            self.path, self.key, name="Node A", base_url="https://vpn-a.example.com",
            username="api-user", password="secret-a", verify_tls=True, inbound_ids=[4], panel_type="sanaei",
        )
        second = save_panel(
            self.path, self.key, name="Node B", base_url="https://vpn-b.example.com",
            username="api-user", password="secret-b", verify_tls=True, inbound_ids=[4], panel_type="3x_ui",
        )
        cfg = SimpleNamespace(
            database_path=self.path, encryption_key=self.key,
            panel_base_url="", panel_username="", panel_password="",
            verify_tls=True, dry_run=False,
        )

        class FakePanel:
            def __init__(self, label):
                self.label = label
                self.closed = False
            async def list_inbounds(self):
                return [{"id": 4, "protocol": "vless", "port": 443, "enable": True, "remark": self.label}]
            async def close(self):
                self.closed = True

        clients = [FakePanel("east"), FakePanel("west")]
        with patch("app.multi_vpnui.panel_client", side_effect=clients):
            rows = asyncio.run(list_all_inbounds(cfg))
        self.assertEqual([row["_panel_id"] for row in rows], [first, second])
        self.assertEqual([row["_panel_name"] for row in rows], ["Node A", "Node B"])
        self.assertEqual([row["_panel_type"] for row in rows], ["sanaei", "3x_ui"])
        self.assertEqual([row["id"] for row in rows], [4, 4])
        self.assertTrue(all(client.closed for client in clients))

    def test_legacy_account_route_is_resolved_and_persisted_before_client_open(self):
        from app.multi_vpnui import save_panel
        from app.db import connect, init_db

        async def prepare():
            await init_db(self.path, [])
            async with connect(self.path) as db:
                cur = await db.execute("""
                    INSERT INTO accounts
                    (telegram_id,username,protocol,inbound_id,panel_identity,credential_enc,email,
                     volume_gb,expiry_ms,status)
                    VALUES(1,'legacy-route','vless',4,'uuid','enc','legacy-route@example.invalid',
                           5,9999999999999,'active')
                """)
                await db.commit()
                return int(cur.lastrowid)

        account_id = asyncio.run(prepare())
        panel_id = save_panel(
            self.path, self.key, name="East", base_url="https://east.example",
            username="api", password="secret", verify_tls=True, inbound_ids=[4],
        )
        fake = object()
        cfg = SimpleNamespace(
            database_path=self.path, encryption_key=self.key,
            panel_base_url="https://legacy.example", panel_username="legacy-user",
            panel_password="legacy-secret", verify_tls=True, dry_run=False,
        )
        account = {"id": account_id, "inbound_id": 4, "panel_id": None}
        with patch("app.multi_vpnui.panel_client", return_value=fake) as factory:
            self.assertIs(panel_client_for_account(cfg, account), fake)
        factory.assert_called_once_with(cfg, panel_id=panel_id)
        with sqlite3.connect(self.path) as db:
            stored = db.execute("SELECT panel_id FROM accounts WHERE id=?", (account_id,)).fetchone()[0]
        self.assertEqual(stored, panel_id)

    def test_username_collision_check_uses_explicit_panel_and_closes_client(self):
        class FakePanel:
            def __init__(self):
                self.closed = False
                self.checked = None
            async def existing_usernames(self, inbound_ids):
                self.checked = inbound_ids
                return {"taken"}
            async def close(self):
                self.closed = True

        fake = FakePanel()
        cfg = SimpleNamespace()
        with patch("app.multi_vpnui.panel_client", return_value=fake) as factory:
            result = asyncio.run(existing_usernames_for_route(cfg, 4, panel_id=12))
        factory.assert_called_once_with(cfg, panel_id=12)
        self.assertEqual(result, {"taken"})
        self.assertEqual(fake.checked, [4])
        self.assertTrue(fake.closed)

    def test_username_collision_check_resolves_representative_owned_panel(self):
        class FakePanel:
            closed = False
            async def existing_usernames(self, inbound_ids):
                self.checked = inbound_ids
                return {"rep-user"}
            async def close(self):
                self.closed = True

        fake = FakePanel()
        cfg = SimpleNamespace()
        with patch("app.representative_panel.panel_for_representative", return_value=fake) as factory:
            result = asyncio.run(existing_usernames_for_route(cfg, 7, representative_id=31))
        factory.assert_called_once_with(cfg, 31)
        self.assertEqual(result, {"rep-user"})
        self.assertEqual(fake.checked, [7])
        self.assertTrue(fake.closed)

    def test_delete_is_soft_disable_to_preserve_account_origin(self):
        pid = save_panel(
            self.path, self.key, name="Node A", base_url="https://vpn-a.example.com",
            username="api-user", password="super-secret", verify_tls=True, inbound_ids=[4],
        )
        self.assertTrue(delete_panel(self.path, pid))
        self.assertEqual(list_panels(self.path)[0]["enabled"], 0)


if __name__ == "__main__":
    unittest.main()
