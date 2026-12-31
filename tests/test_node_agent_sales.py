import asyncio
import os
import tempfile
import unittest
from types import SimpleNamespace
from unittest.mock import patch

from app.db import connect
from app.panel_accounts import ensure_panel_account_schema
from app.node_agent_sales import delete_node_agent_account


class FakeNodeClient:
    def __init__(self, peers):
        self.peers = list(peers)
        self.closed = False
        self.deleted = []

    async def list_wireguard_peers(self):
        return list(self.peers)

    async def delete_wireguard_peer(self, peer_id):
        self.deleted.append(peer_id)
        self.peers = [p for p in self.peers if p["peer_id"] != peer_id]
        return True

    async def set_wireguard_peer_enabled(self, peer_id, enabled):
        peer = next(p for p in self.peers if p["peer_id"] == peer_id)
        peer["enabled"] = bool(enabled)
        return peer

    async def close(self):
        self.closed = True


class NodeAgentSalesDeleteTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        fd, self.path = tempfile.mkstemp(suffix=".sqlite3")
        os.close(fd)
        async with connect(self.path) as db:
            await db.executescript("""
                CREATE TABLE accounts(
                    id INTEGER PRIMARY KEY, username TEXT, protocol TEXT,
                    status TEXT NOT NULL DEFAULT 'active'
                );
                CREATE TABLE orders(id INTEGER PRIMARY KEY, username TEXT, status TEXT);
            """)
            await ensure_panel_account_schema(db)
            await db.execute(
                "INSERT INTO accounts(id,username,protocol,status) VALUES(7,'wg-user','wg-c','active')"
            )
            await db.commit()
        self.cfg = SimpleNamespace(database_path=self.path, encryption_key="test-key")
        self.account = {"id": 7, "protocol": "wg-c", "status": "active"}
        self.link = {
            "panel_type": "node_agent", "panel_instance_id": "wg-eu",
            "provider_user_id": "peer-uuid",
            "metadata": {"public_key": "pub-key-expected"},
        }

    async def asyncTearDown(self):
        os.unlink(self.path)

    async def test_delete_uses_exact_node_and_marks_local_state_after_remote_absence(self):
        fake = FakeNodeClient([{
            "peer_id": "peer-uuid", "public_key": "pub-key-expected"
        }])
        with patch("app.node_agent_sales.build_node_agent_client",
                   return_value=({"node_id": "wg-eu"}, fake)) as builder:
            result = await delete_node_agent_account(
                self.cfg, 7, self.account, self.link
            )
        self.assertIn("حذف", result)
        builder.assert_called_once_with(self.path, "test-key", "wg-eu")
        self.assertEqual(fake.deleted, ["peer-uuid"])
        self.assertTrue(fake.closed)
        async with connect(self.path) as db:
            account = await (await db.execute(
                "SELECT status FROM accounts WHERE id=7"
            )).fetchone()
            operation = await (await db.execute(
                "SELECT status,result_json FROM panel_operations WHERE account_id=7"
            )).fetchone()
        self.assertEqual(account["status"], "deleted")
        self.assertEqual(operation["status"], "succeeded")
        self.assertIn('"node_id": "wg-eu"', operation["result_json"])

    async def test_mismatched_remote_public_key_fails_closed_and_marks_unknown(self):
        fake = FakeNodeClient([{
            "peer_id": "peer-uuid", "public_key": "different-key"
        }])
        with patch("app.node_agent_sales.build_node_agent_client",
                   return_value=({"node_id": "wg-eu"}, fake)):
            with self.assertRaisesRegex(RuntimeError, "public key"):
                await delete_node_agent_account(
                    self.cfg, 7, self.account, self.link
                )
        self.assertEqual(fake.deleted, [])
        self.assertTrue(fake.closed)
        async with connect(self.path) as db:
            account = await (await db.execute(
                "SELECT status FROM accounts WHERE id=7"
            )).fetchone()
            operation = await (await db.execute(
                "SELECT status FROM panel_operations WHERE account_id=7"
            )).fetchone()
        self.assertEqual(account["status"], "active")
        self.assertEqual(operation["status"], "unknown")

    async def test_enable_disable_updates_exact_peer_and_account_status(self):
        from app.node_agent_sales import set_node_agent_account_enabled
        fake = FakeNodeClient([{
            "peer_id": "peer-uuid", "public_key": "pub-key-expected", "enabled": True
        }])
        with patch("app.node_agent_sales.build_node_agent_client",
                   return_value=({"node_id": "wg-eu"}, fake)) as builder:
            result = await set_node_agent_account_enabled(
                self.cfg, 7, self.account, self.link, False
            )
        self.assertIn("تأیید", result)
        builder.assert_called_once_with(self.path, "test-key", "wg-eu")
        self.assertFalse(fake.peers[0]["enabled"])
        self.assertTrue(fake.closed)
        async with connect(self.path) as db:
            account = await (await db.execute("SELECT status FROM accounts WHERE id=7")).fetchone()
            operation = await (await db.execute("SELECT status FROM panel_operations WHERE account_id=7")).fetchone()
        self.assertEqual(account["status"], "disabled")
        self.assertEqual(operation["status"], "succeeded")

    async def test_expired_account_cannot_be_reenabled_or_contact_node(self):
        from app.node_agent_sales import set_node_agent_account_enabled
        with patch("app.node_agent_sales.build_node_agent_client") as builder:
            with self.assertRaisesRegex(ValueError, "Expired WireGuard accounts"):
                await set_node_agent_account_enabled(
                    self.cfg, 7,
                    {**self.account, "status": "expired", "expiry_ms": 1},
                    self.link, True,
                )
        builder.assert_not_called()

    async def test_account_with_elapsed_expiry_cannot_be_reenabled(self):
        from app.node_agent_sales import set_node_agent_account_enabled
        with patch("app.node_agent_sales.build_node_agent_client") as builder:
            with self.assertRaisesRegex(ValueError, "Expired WireGuard accounts"):
                await set_node_agent_account_enabled(
                    self.cfg, 7,
                    {**self.account, "status": "disabled", "expiry_ms": 1},
                    self.link, True,
                )
        builder.assert_not_called()

    async def test_deleted_account_never_calls_remote_node(self):
        with patch("app.node_agent_sales.build_node_agent_client") as builder:
            with self.assertRaisesRegex(ValueError, "already been deleted"):
                await delete_node_agent_account(
                    self.cfg, 7, {**self.account, "status": "deleted"}, self.link
                )
        builder.assert_not_called()

    async def test_non_wireguard_account_is_rejected(self):
        with self.assertRaisesRegex(ValueError, "not WireGuard"):
            await delete_node_agent_account(
                self.cfg, 7, {**self.account, "protocol": "vless"}, self.link
            )


if __name__ == "__main__":
    unittest.main()
