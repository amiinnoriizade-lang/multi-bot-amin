import os
import tempfile
import unittest

from app.db import add_renewal_order, connect, init_db


class TestRenewalPlanCatalogRouting(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        handle = tempfile.NamedTemporaryFile(suffix=".sqlite3", delete=False)
        self.path = handle.name
        handle.close()
        await init_db(self.path, [])
        async with connect(self.path) as db:
            await db.execute(
                "INSERT INTO users(telegram_id,username) VALUES(100,'buyer')"
            )
            await db.execute(
                """INSERT INTO accounts
                (telegram_id,username,protocol,inbound_id,panel_id,panel_identity,
                 credential_enc,email,volume_gb,expiry_ms,status)
                VALUES(100,'buyer-vpn','vless',3,77,'client-uuid','enc',
                       'buyer-vpn@example.invalid',10,1900000000000,'active')"""
            )
            # This is a general sales plan that was originally entered while
            # another server/Inbound was selected. Renewal must still use the
            # existing account's own panel and Inbound.
            await db.execute(
                """INSERT INTO plans
                (code,protocol,inbound_id,panel_id,volume_gb,months,price,enabled)
                VALUES('general-vless','vless',99,55,20,2,50000,1)"""
            )
            await db.commit()

    async def asyncTearDown(self):
        os.unlink(self.path)

    async def test_manager_renewal_uses_catalog_plan_but_keeps_original_account_route(self):
        order_id, plan = await add_renewal_order(
            self.path, 100, 1, "general-vless"
        )
        self.assertEqual((plan["volume_gb"], plan["months"], plan["price"]),
                         (20, 2, 50000))
        async with connect(self.path) as db:
            order = await (await db.execute(
                "SELECT protocol,inbound_id,panel_id,renewal_account_id,volume_gb,months "
                "FROM orders WHERE id=?", (order_id,)
            )).fetchone()
        self.assertEqual(
            (order["protocol"], order["inbound_id"], order["panel_id"],
             order["renewal_account_id"], order["volume_gb"], order["months"]),
            ("vless", 3, 77, 1, 20, 2),
        )

    async def test_protocol_mismatch_is_still_rejected(self):
        async with connect(self.path) as db:
            await db.execute("UPDATE plans SET protocol='vmess' WHERE code='general-vless'")
            await db.commit()
        with self.assertRaisesRegex(ValueError, "پروتکل"):
            await add_renewal_order(self.path, 100, 1, "general-vless")


if __name__ == "__main__":
    unittest.main()
