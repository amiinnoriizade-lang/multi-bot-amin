import os
import sqlite3
import tempfile
import unittest
from types import SimpleNamespace
from unittest.mock import patch

from cryptography.fernet import Fernet

from app.multi_vpnui import save_panel
from app.resellers import create_representative, ensure_schema
from app.security import SecretBox
from app.representative_panel import panel_for_representative


class TestRepresentativePanelRouting(unittest.TestCase):
    def setUp(self):
        fd, self.path = tempfile.mkstemp(suffix=".sqlite3")
        os.close(fd)
        self.key = Fernet.generate_key().decode()
        with sqlite3.connect(self.path) as conn:
            conn.row_factory = sqlite3.Row
            ensure_schema(conn)
            self.rep_id = create_representative(
                conn, "rep_route", "representative-password-123", "Route Rep"
            )
            conn.execute(
                """INSERT INTO representative_vpnui_links
                   (representative_id,vpnui_username,password_enc,panel_id)
                   VALUES(?,?,?,?)""",
                (self.rep_id, "reseller-login", SecretBox(self.key).enc("reseller-secret"), 0),
            )
            conn.commit()
        self.cfg = SimpleNamespace(
            database_path=self.path,
            encryption_key=self.key,
            panel_type="vpn_ui",
            panel_base_url="https://legacy.example",
            panel_username="manager-admin",
            panel_password="manager-secret",
            verify_tls=True,
            dry_run=False,
        )

    def tearDown(self):
        os.unlink(self.path)

    def test_registered_panel_uses_representative_credentials_not_admin_credentials(self):
        panel_id = save_panel(
            self.path, self.key, name="Reseller node",
            base_url="https://reseller-node.example", username="panel-admin",
            password="panel-admin-secret", verify_tls=False, inbound_ids=[7],
            panel_type="sanaei",
        )
        with sqlite3.connect(self.path) as conn:
            conn.execute(
                "UPDATE representative_vpnui_links SET panel_id=? WHERE representative_id=?",
                (panel_id, self.rep_id),
            )
            conn.commit()

        fake = object()
        with patch("app.panels.factory.create_vpnui_client", return_value=fake) as factory:
            actual = panel_for_representative(self.cfg, self.rep_id)

        self.assertIs(actual, fake)
        factory.assert_called_once_with(
            "sanaei", "https://reseller-node.example", "reseller-login",
            "reseller-secret", False, False,
        )

    def test_legacy_representative_link_defaults_to_legacy_connection(self):
        fake = object()
        with patch("app.panels.factory.create_vpnui_client", return_value=fake) as factory:
            actual = panel_for_representative(self.cfg, self.rep_id)
        self.assertIs(actual, fake)
        factory.assert_called_once_with(
            "vpn_ui", "https://legacy.example", "reseller-login",
            "reseller-secret", True, False,
        )

    def test_disabled_registered_panel_fails_closed(self):
        panel_id = save_panel(
            self.path, self.key, name="Disabled node",
            base_url="https://disabled.example", username="panel-admin",
            password="panel-admin-secret", verify_tls=True, inbound_ids=[9],
        )
        with sqlite3.connect(self.path) as conn:
            conn.execute("UPDATE vpnui_panels SET enabled=0 WHERE id=?", (panel_id,))
            conn.execute(
                "UPDATE representative_vpnui_links SET panel_id=? WHERE representative_id=?",
                (panel_id, self.rep_id),
            )
            conn.commit()
        with self.assertRaisesRegex(ValueError, "غیرفعال"):
            panel_for_representative(self.cfg, self.rep_id)

    def test_missing_registered_panel_never_falls_back_to_default(self):
        with sqlite3.connect(self.path) as conn:
            conn.execute(
                "UPDATE representative_vpnui_links SET panel_id=999 WHERE representative_id=?",
                (self.rep_id,),
            )
            conn.commit()
        with self.assertRaisesRegex(ValueError, "پیدا نشد"):
            panel_for_representative(self.cfg, self.rep_id)


    def test_existing_representative_links_migrate_to_legacy_panel_zero(self):
        fd, legacy_path = tempfile.mkstemp(suffix=".sqlite3")
        os.close(fd)
        try:
            with sqlite3.connect(legacy_path) as conn:
                conn.execute("""CREATE TABLE representative_vpnui_links (
                    representative_id INTEGER PRIMARY KEY,
                    vpnui_username TEXT NOT NULL UNIQUE COLLATE NOCASE,
                    password_enc TEXT NOT NULL,
                    verified_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
                    created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
                    updated_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
                )""")
                conn.execute(
                    "INSERT INTO representative_vpnui_links(representative_id,vpnui_username,password_enc) VALUES(1,'old-reseller','encrypted')"
                )
                ensure_schema(conn)
                columns = {row[1] for row in conn.execute(
                    "PRAGMA table_info(representative_vpnui_links)"
                )}
                self.assertIn("panel_id", columns)
                row = conn.execute(
                    "SELECT vpnui_username,panel_id FROM representative_vpnui_links WHERE representative_id=1"
                ).fetchone()
                self.assertEqual(row, ("old-reseller", 0))
        finally:
            os.unlink(legacy_path)
