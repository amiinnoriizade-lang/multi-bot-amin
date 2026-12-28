import asyncio
import json
import os
import sqlite3
import tempfile
import unittest
from unittest.mock import patch

from app.panel_reconciliation import (
    ReconciliationError,
    inspect_unresolved_operation,
)


class FakeClient:
    def __init__(self, user):
        self.user = user
        self.lookups = []
        self.closed = False

    async def get_user(self, username):
        self.lookups.append(("get_user", username))
        return self.user

    async def get_user_by_username(self, username):
        self.lookups.append(("get_user_by_username", username))
        return self.user

    async def close(self):
        self.closed = True


class PanelReconciliationTest(unittest.TestCase):
    def setUp(self):
        fd, self.path = tempfile.mkstemp()
        os.close(fd)
        with sqlite3.connect(self.path) as conn:
            conn.executescript("""
                CREATE TABLE accounts(id INTEGER PRIMARY KEY, username TEXT);
                CREATE TABLE orders(id INTEGER PRIMARY KEY, username TEXT);
                CREATE TABLE panel_operations(
                    id INTEGER PRIMARY KEY, account_id INTEGER, order_id INTEGER,
                    operation_type TEXT, status TEXT, request_json TEXT
                );
            """)

    def tearDown(self):
        if os.path.exists(self.path):
            os.unlink(self.path)

    def add_operation(self, *, status="unknown", panel_type="marzban",
                      instance_id="west-1", username="audit_user",
                      provider_user_id=None, operation_type="topup"):
        request = {
            "panel_type": panel_type,
            "panel_instance_id": instance_id,
            "username": username,
        }
        if provider_user_id is not None:
            request["provider_user_id"] = provider_user_id
        with sqlite3.connect(self.path) as conn:
            conn.execute("INSERT INTO accounts(id,username) VALUES(7,?)", (username,))
            conn.execute(
                """INSERT INTO panel_operations
                   (id,account_id,operation_type,status,request_json)
                   VALUES(31,7,?,?,?)""",
                (operation_type, status, json.dumps(request)),
            )

    def test_reads_exact_native_instance_and_returns_only_safe_normalized_fields(self):
        self.add_operation(provider_user_id="42")
        user = {
            "id": 42,
            "username": "audit_user",
            "status": "active",
            "used_traffic": 100,
            "data_limit": 1000,
            "expire": 1900000000,
            "subscription_url": "https://secret.example/sub/token",
        }
        client = FakeClient(user)
        instance = {"panel_type": "marzban", "instance_id": "west-1"}

        async def run():
            return await inspect_unresolved_operation(self.path, "fernet-key", 31)

        with patch("app.panel_reconciliation.build_native_panel_adapter",
                   return_value=(instance, client, object())) as factory:
            result = asyncio.run(run())

        factory.assert_called_once_with(self.path, "fernet-key", "west-1")
        self.assertEqual(client.lookups, [("get_user", "audit_user")])
        self.assertTrue(client.closed)
        self.assertEqual(result["provider_user_id"], "42")
        self.assertEqual(result["provider_status"], "active")
        self.assertEqual(result["used_bytes"], 100)
        self.assertEqual(result["limit_bytes"], 1000)
        self.assertTrue(result["inspection_only"])
        self.assertNotIn("subscription_url", result)
        self.assertNotIn("request_json", result)


    def test_refuses_missing_provider_id_when_journal_has_one(self):
        self.add_operation(provider_user_id="42")
        client = FakeClient({"username": "audit_user", "status": "active"})
        instance = {"panel_type": "marzban", "instance_id": "west-1"}

        async def run():
            return await inspect_unresolved_operation(self.path, "fernet-key", 31)

        with patch("app.panel_reconciliation.build_native_panel_adapter",
                   return_value=(instance, client, object())):
            with self.assertRaisesRegex(ReconciliationError, "شناسه کاربر پنل"):
                asyncio.run(run())
        self.assertTrue(client.closed)

    def test_refuses_instance_type_mismatch_and_closes_client(self):
        self.add_operation(panel_type="marzban")
        client = FakeClient({"username": "audit_user"})
        instance = {"panel_type": "remnawave", "instance_id": "west-1"}

        async def run():
            return await inspect_unresolved_operation(self.path, "fernet-key", 31)

        with patch("app.panel_reconciliation.build_native_panel_adapter",
                   return_value=(instance, client, object())):
            with self.assertRaises(ReconciliationError):
                asyncio.run(run())
        self.assertEqual(client.lookups, [])
        self.assertTrue(client.closed)

    def test_refuses_resolved_operation_before_contacting_provider(self):
        self.add_operation(status="succeeded")
        with patch("app.panel_reconciliation.build_native_panel_adapter") as factory:
            with self.assertRaises(ReconciliationError):
                asyncio.run(inspect_unresolved_operation(self.path, "fernet-key", 31))
        factory.assert_not_called()

    def test_remnawave_uses_explicit_username_lookup(self):
        self.add_operation(panel_type="remnawave")
        client = FakeClient({
            "id": 900,
            "username": "audit_user",
            "status": "ACTIVE",
            "trafficLimitBytes": 0,
            "userTraffic": {"usedTrafficBytes": 55},
        })
        instance = {"panel_type": "remnawave", "instance_id": "west-1"}

        async def run():
            return await inspect_unresolved_operation(self.path, "fernet-key", 31)

        with patch("app.panel_reconciliation.build_native_panel_adapter",
                   return_value=(instance, client, object())):
            result = asyncio.run(run())
        self.assertEqual(client.lookups, [("get_user_by_username", "audit_user")])
        self.assertEqual(result["provider_user_id"], "900")
        self.assertTrue(result["unlimited_quota"])


if __name__ == "__main__":
    unittest.main()
