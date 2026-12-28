import asyncio
import json
import os
import tempfile
import unittest

from cryptography.fernet import Fernet

from app.db import connect, init_db
from app.multi_vpnui import save_panel, set_panel_enabled
from app.panel_routing import ROUTED_TABLES, resolve_vpnui_panel_id


class TestProviderQualifiedVPNUIRouting(unittest.TestCase):
    def setUp(self):
        fd, self.path = tempfile.mkstemp(suffix=".sqlite3")
        os.close(fd)
        self.key = Fernet.generate_key().decode()

    def tearDown(self):
        if os.path.exists(self.path):
            os.unlink(self.path)

    def test_migration_adds_catalog_scope_and_preserves_legacy_rows(self):
        async def go():
            await init_db(self.path, [])
            async with connect(self.path) as db:
                for table in ROUTED_TABLES:
                    columns = {
                        row["name"]
                        for row in await (await db.execute(f"PRAGMA table_info({table})")).fetchall()
                    }
                    self.assertIn("panel_id", columns, table)
                for table in ("orders", "accounts"):
                    columns = {
                        row["name"]
                        for row in await (await db.execute(f"PRAGMA table_info({table})")).fetchall()
                    }
                    self.assertIn("panel_id", columns, table)
                cur = await db.execute("""
                    INSERT INTO orders
                    (telegram_id,plan_code,username,protocol,inbound_id,volume_gb,months,amount)
                    VALUES(1,'legacy','legacy_user','vless',4,5,1,100)
                """)
                row = await (await db.execute(
                    "SELECT panel_id FROM orders WHERE id=?", (cur.lastrowid,)
                )).fetchone()
                self.assertIsNone(row["panel_id"])
                await db.commit()
        asyncio.run(go())

    def test_explicit_panel_route_is_validated_and_legacy_default_is_preserved(self):
        async def go():
            await init_db(self.path, [])
            panel_id = save_panel(
                self.path, self.key, name="East", base_url="https://east.example",
                username="api", password="secret", verify_tls=True, inbound_ids=[4, 5],
            )
            self.assertEqual(resolve_vpnui_panel_id(self.path, 4), panel_id)
            self.assertIsNone(resolve_vpnui_panel_id(self.path, 99))
            self.assertEqual(resolve_vpnui_panel_id(self.path, 4, panel_id), panel_id)
            self.assertIsNone(resolve_vpnui_panel_id(self.path, 4, 0))
            with self.assertRaisesRegex(ValueError, "does not belong"):
                resolve_vpnui_panel_id(self.path, 99, panel_id)
            with self.assertRaisesRegex(ValueError, "does not exist"):
                resolve_vpnui_panel_id(self.path, 4, 999)
            self.assertTrue(set_panel_enabled(self.path, panel_id, False))
            with self.assertRaisesRegex(ValueError, "disabled"):
                resolve_vpnui_panel_id(self.path, 4, panel_id)
        asyncio.run(go())

    def test_duplicate_numeric_inbounds_can_be_disambiguated_explicitly(self):
        async def go():
            await init_db(self.path, [])
            east = save_panel(
                self.path, self.key, name="East", base_url="https://east.example",
                username="api", password="secret", verify_tls=True, inbound_ids=[4],
            )
            west = save_panel(
                self.path, self.key, name="West", base_url="https://west.example",
                username="api", password="secret", verify_tls=True, inbound_ids=[5],
            )
            # Simulate the future state after overlap protection is removed:
            # the route resolver must never guess when numeric IDs collide.
            async with connect(self.path) as db:
                await db.execute(
                    "UPDATE vpnui_panels SET inbound_ids_json=? WHERE id=?",
                    (json.dumps([4]), west),
                )
                await db.commit()
            self.assertEqual(resolve_vpnui_panel_id(self.path, 4, east), east)
            self.assertEqual(resolve_vpnui_panel_id(self.path, 4, west), west)
            with self.assertRaisesRegex(ValueError, "multiple"):
                resolve_vpnui_panel_id(self.path, 4)
        asyncio.run(go())


if __name__ == "__main__":
    unittest.main()
