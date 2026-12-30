import os
import tempfile
import unittest

from app.db import connect
from app.panel_accounts import (
    begin_panel_operation,
    ensure_panel_account_schema,
    finish_panel_operation,
    reconcile_panel_operation_not_applied,
)


class TestPanelOperationReconciliation(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        fd, self.path = tempfile.mkstemp(suffix=".sqlite3")
        os.close(fd)
        async with connect(self.path) as db:
            await db.executescript("""
                CREATE TABLE accounts(id INTEGER PRIMARY KEY, username TEXT);
                CREATE TABLE orders(
                    id INTEGER PRIMARY KEY, username TEXT,
                    status TEXT NOT NULL, error TEXT,
                    updated_at TEXT DEFAULT CURRENT_TIMESTAMP
                );
            """)
            await ensure_panel_account_schema(db)
            await db.execute("INSERT INTO accounts(id,username) VALUES(1,'safe-user')")
            await db.execute(
                "INSERT INTO orders(id,username,status) VALUES(1,'safe-user','processing')"
            )
            await db.execute(
                "INSERT INTO orders(id,username,status) VALUES(2,'safe-user','processing')"
            )
            await db.commit()

    async def asyncTearDown(self):
        os.unlink(self.path)

    async def test_unknown_create_can_be_reconciled_only_after_provider_confirms_absence(self):
        operation, created = await begin_panel_operation(
            self.path, order_id=1, operation_type="create",
            idempotency_key="order:1:create",
            request={"panel_type": "marzban", "panel_instance_id": "mb-east"},
        )
        self.assertTrue(created)
        async with connect(self.path) as db:
            await db.execute(
                "UPDATE orders SET status='provisioning_unknown' WHERE id=1"
            )
            await db.commit()
        self.assertTrue(await finish_panel_operation(
            self.path, operation["id"], status="unknown",
            error="Provider request timed out; remote result unknown.",
        ))
        with self.assertRaisesRegex(ValueError, "12 and 1000"):
            await reconcile_panel_operation_not_applied(
                self.path, operation["id"], actor="admin-1", note="no"
            )
        self.assertTrue(await reconcile_panel_operation_not_applied(
            self.path, operation["id"], actor="admin-1",
            note="Provider account lookup confirmed the username is absent.",
        ))
        async with connect(self.path) as db:
            order = await (await db.execute(
                "SELECT status FROM orders WHERE id=1"
            )).fetchone()
            journal = await (await db.execute(
                "SELECT status,result_json FROM panel_operations WHERE id=?",
                (operation["id"],),
            )).fetchone()
        self.assertEqual(order["status"], "review")
        self.assertEqual(journal["status"], "failed")
        self.assertIn("provider_confirmed_not_applied", journal["result_json"])
        self.assertFalse(await reconcile_panel_operation_not_applied(
            self.path, operation["id"], actor="admin-1",
            note="Provider account lookup confirmed the username is absent.",
        ))

    async def test_unknown_topup_returns_related_order_to_review_after_provider_absence_confirmed(self):
        operation, created = await begin_panel_operation(
            self.path, account_id=1, order_id=2, operation_type="topup",
            idempotency_key="order:2:topup",
            request={"panel_type": "marzban", "panel_instance_id": "mb-east"},
        )
        self.assertTrue(created)
        async with connect(self.path) as db:
            await db.execute(
                "UPDATE orders SET status='provisioning_unknown' WHERE id=2"
            )
            await db.commit()
        self.assertTrue(await finish_panel_operation(
            self.path, operation["id"], status="unknown",
            error="Provider request timed out; remote result unknown.",
        ))
        self.assertTrue(await reconcile_panel_operation_not_applied(
            self.path, operation["id"], actor="admin-1",
            note="Provider user lookup confirms quota was not modified.",
        ))
        async with connect(self.path) as db:
            order = await (await db.execute(
                "SELECT status FROM orders WHERE id=2"
            )).fetchone()
            journal = await (await db.execute(
                "SELECT status FROM panel_operations WHERE id=?", (operation["id"],)
            )).fetchone()
        self.assertEqual(order["status"], "review")
        self.assertEqual(journal["status"], "failed")

    async def test_pending_operation_cannot_be_marked_not_applied(self):
        operation, _ = await begin_panel_operation(
            self.path, order_id=1, operation_type="create",
            idempotency_key="order:1:create",
        )
        with self.assertRaisesRegex(ValueError, "Only an unknown"):
            await reconcile_panel_operation_not_applied(
                self.path, operation["id"], actor="admin-1",
                note="Provider lookup confirms no account was created.",
            )
        async with connect(self.path) as db:
            order = await (await db.execute(
                "SELECT status FROM orders WHERE id=1"
            )).fetchone()
        self.assertEqual(order["status"], "processing")


if __name__ == "__main__":
    unittest.main()
