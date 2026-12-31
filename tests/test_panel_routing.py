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
            self.assertEqual(resolve_vpnui_panel_id(self.path, 99), 0)
            self.assertEqual(resolve_vpnui_panel_id(self.path, 4, panel_id), panel_id)
            self.assertEqual(resolve_vpnui_panel_id(self.path, 4, 0), 0)
            with self.assertRaisesRegex(ValueError, "does not belong"):
                resolve_vpnui_panel_id(self.path, 99, panel_id)
            with self.assertRaisesRegex(ValueError, "does not exist"):
                resolve_vpnui_panel_id(self.path, 4, 999)
            self.assertTrue(set_panel_enabled(self.path, panel_id, False))
            with self.assertRaisesRegex(ValueError, "disabled"):
                resolve_vpnui_panel_id(self.path, 4, panel_id)
            with self.assertRaisesRegex(ValueError, "disabled"):
                resolve_vpnui_panel_id(self.path, 4)
        asyncio.run(go())

    def test_sales_orders_inherit_panel_identity_from_their_catalog_or_account(self):
        async def go():
            from app.db import add_order, add_custom_order, add_dynamic_service, add_renewal_order
            await init_db(self.path, [{
                "code": "panel-plan", "protocol": "vless",
                "volume_gb": 5, "months": 1, "price": 100,
            }])
            panel_id = save_panel(
                self.path, self.key, name="East", base_url="https://east.example",
                username="api", password="secret", verify_tls=True, inbound_ids=[4],
            )
            async with connect(self.path) as db:
                await db.execute("UPDATE plans SET panel_id=? WHERE code='panel-plan'", (panel_id,))
                await db.commit()
            order_id, _ = await add_order(self.path, 10, "panel-plan", "paneluser", 4)
            async with connect(self.path) as db:
                row = await (await db.execute("SELECT panel_id FROM orders WHERE id=?", (order_id,))).fetchone()
                self.assertEqual(row["panel_id"], panel_id)

            await add_dynamic_service(
                self.path, "panel-dynamic", "vless", 1, 100, 1, 50, 4,
                panel_id=panel_id,
            )
            async with connect(self.path) as db:
                row = await (await db.execute(
                    "SELECT panel_id FROM dynamic_services WHERE code='panel-dynamic'"
                )).fetchone()
                self.assertEqual(row["panel_id"], panel_id)
            dynamic_order_id, _ = await add_custom_order(
                self.path, 11, "panel-dynamic", 3, "dynamicuser", 4,
            )
            async with connect(self.path) as db:
                row = await (await db.execute("SELECT panel_id FROM orders WHERE id=?", (dynamic_order_id,))).fetchone()
                self.assertEqual(row["panel_id"], panel_id)

            async with connect(self.path) as db:
                cur = await db.execute("""
                    INSERT INTO accounts
                    (telegram_id,username,protocol,inbound_id,panel_identity,credential_enc,email,
                     volume_gb,expiry_ms,status,panel_id)
                    VALUES(12,'renewroute','vless',4,'uuid','enc','renewroute@example.invalid',
                           5,9999999999999,'active',?)
                """, (panel_id,))
                account_id = int(cur.lastrowid)
                await db.commit()
            renewal_id, _ = await add_renewal_order(self.path, 12, account_id, "panel-plan")
            async with connect(self.path) as db:
                row = await (await db.execute("SELECT panel_id FROM orders WHERE id=?", (renewal_id,))).fetchone()
                self.assertEqual(row["panel_id"], panel_id)
        asyncio.run(go())

    def test_renewal_catalog_plan_can_be_used_across_servers_with_same_protocol(self):
        async def go():
            await init_db(self.path, [{
                "code": "renew-plan", "protocol": "vless",
                "volume_gb": 5, "months": 1, "price": 100,
            }])
            east = save_panel(
                self.path, self.key, name="East", base_url="https://east.example",
                username="api", password="secret", verify_tls=True, inbound_ids=[4],
            )
            west = save_panel(
                self.path, self.key, name="West", base_url="https://west.example",
                username="api", password="secret", verify_tls=True, inbound_ids=[4],
            )
            async with connect(self.path) as db:
                await db.execute("UPDATE plans SET panel_id=? WHERE code='renew-plan'", (west,))
                cur = await db.execute("""
                    INSERT INTO accounts
                    (telegram_id,username,protocol,inbound_id,panel_identity,credential_enc,email,
                     volume_gb,expiry_ms,status,panel_id)
                    VALUES(20,'east-user','vless',4,'uuid','enc','east-user@example.invalid',
                           5,9999999999999,'active',?)
                """, (east,))
                account_id = int(cur.lastrowid)
                await db.commit()
            from app.db import add_renewal_order
            renewal_id, _ = await add_renewal_order(
                self.path, 20, account_id, "renew-plan")
            async with connect(self.path) as db:
                order = await (await db.execute(
                    "SELECT panel_id,inbound_id,renewal_account_id FROM orders WHERE id=?",
                    (renewal_id,)
                )).fetchone()
            self.assertEqual((order["panel_id"], order["inbound_id"],
                              order["renewal_account_id"]), (east, 4, account_id))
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
