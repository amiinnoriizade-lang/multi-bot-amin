import asyncio
import os
import tempfile
import unittest
from types import SimpleNamespace
from unittest.mock import patch

from app.db import connect
from app.panel_accounts import ensure_panel_account_schema
from app.node_agent_sales import (delete_node_agent_account, provision_node_agent_order,
                                  update_node_agent_account_limits)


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

    async def test_paid_order_provisioning_keeps_private_key_encrypted_and_returns_config(self):
        import base64
        from cryptography.fernet import Fernet
        self.cfg.encryption_key = Fernet.generate_key().decode()
        from app.wireguard import wireguard_public_key
        private_key = base64.b64encode(b"k" * 32).decode()
        public = wireguard_public_key(private_key)
        server_key = base64.b64encode(b"s" * 32).decode()
        peer = {"peer_id":"peer-new","public_key":public,"address":"10.8.0.2/32",
                "endpoint":"vpn.example.test:51820","server_public_key":server_key,
                "dns":"1.1.1.1","quota_bytes":5*1024**3,"expires_at_ms":2000000000000}
        class ProvisionClient(FakeNodeClient):
            async def health(self): return {"ok":True}
            async def capabilities(self): return {"wireguard":{"available":True}}
            async def provision_wireguard_peer(self, **kwargs): self.request=kwargs; return peer
        fake=ProvisionClient([])
        order={"id":77,"telegram_id":123,"username":"wg-user","protocol":"wg-c",
               "native_panel_instance_id":"wg-eu","volume_gb":5,"months":1}
        from app.panel_accounts import begin_panel_operation
        async with connect(self.path) as db:
            await db.execute(
                "INSERT INTO orders(id,username,status) VALUES(77,'wg-user','processing')"
            )
            await db.commit()
        operation,_=await begin_panel_operation(
            self.path,order_id=77,operation_type="create",idempotency_key="order:77:create",
            request={"panel_type":"node_agent","panel_instance_id":"wg-eu","protocol":"wg-c",
                     "username":"wg-user","volume_gb":5,"months":1})
        with patch("app.node_agent_sales.build_node_agent_client",return_value=({"node_id":"wg-eu"},fake)) as builder:
            # Even if the clock-based calculation would now produce a later
            # date, retries must send the exact expiry persisted on first attempt.
            with patch("app.node_agent_sales.add_months_ms",return_value=peer["expires_at_ms"] + 3600000):
                with patch("app.node_agent_sales.generate_wireguard_keypair",return_value=(private_key,public)):
                    with patch("app.node_agent_sales.finish_order") as finish:
                        result=await provision_node_agent_order(self.cfg,order,operation["id"])
        builder.assert_called_once_with(self.path,self.cfg.encryption_key,"wg-eu")
        finish.assert_awaited_once()
        args,kwargs=finish.await_args
        self.assertEqual(args[1:3],(77,"peer-new"))
        self.assertEqual(kwargs["panel_operation_id"],operation["id"])
        self.assertEqual(kwargs["provider_link"]["panel_type"],"node_agent")
        self.assertEqual(kwargs["provider_link"]["metadata"]["public_key"],public)
        self.assertNotIn("private_key",kwargs["provider_link"]["metadata"])
        from app.security import SecretBox
        self.assertEqual(SecretBox(self.cfg.encryption_key).dec(args[3][5]),base64.b64encode(b"k"*32).decode())
        self.assertIn(b"[Interface]",result["file_content"])
        self.assertIn(b"[Peer]",result["file_content"])
        async with connect(self.path) as db:
            journal=await (await db.execute(
                "SELECT request_json FROM panel_operations WHERE id=?",(operation["id"],)
            )).fetchone()
        journal_data=__import__("json").loads(journal["request_json"])
        self.assertNotEqual(journal_data.get("wg_private_key_enc"),private_key)
        self.assertEqual(SecretBox(self.cfg.encryption_key).dec(journal_data["wg_private_key_enc"]),private_key)
        self.assertEqual(journal_data.get("wg_public_key"),public)
        self.assertTrue(fake.closed)

        # A retry must reuse the journaled encrypted keypair, never generate a
        # second client identity after a lost response from the remote node.
        retry_op,created=await begin_panel_operation(
            self.path,order_id=77,operation_type="create",idempotency_key="order:77:create",
            request={"panel_type":"node_agent","panel_instance_id":"wg-eu","protocol":"wg-c",
                     "username":"wg-user","volume_gb":5,"months":1})
        self.assertFalse(created)
        self.assertEqual(retry_op["id"],operation["id"])
        retry_fake=ProvisionClient([])
        with patch("app.node_agent_sales.build_node_agent_client",
                   return_value=({"node_id":"wg-eu"},retry_fake)):
            with patch("app.node_agent_sales.add_months_ms",return_value=peer["expires_at_ms"]):
                with patch("app.node_agent_sales.generate_wireguard_keypair",
                           side_effect=AssertionError("retry must not generate a new keypair")):
                    with patch("app.node_agent_sales.finish_order") as retry_finish:
                        retry_result=await provision_node_agent_order(self.cfg,order,operation["id"])
        self.assertEqual(retry_fake.request["public_key"],public)
        self.assertEqual(retry_fake.request["expires_at_ms"],peer["expires_at_ms"])
        self.assertEqual(retry_result["credential"],private_key)
        retry_finish.assert_awaited_once()
        self.assertTrue(retry_fake.closed)

    async def test_node_agent_limit_update_verifies_peer_and_updates_encrypted_mapping(self):
        import json
        async with connect(self.path) as db:
            await db.execute("INSERT INTO orders(id,username,status) VALUES(88,'wg-user','processing')")
            await db.execute("""INSERT INTO panel_account_links
                (account_id,panel_type,panel_instance_id,provider_user_id,provider_username,metadata_json)
                VALUES(7,'node_agent','wg-eu','peer-uuid','wg-user',?)""",
                (json.dumps({"public_key":"pub-key-expected","quota_bytes":1000,
                             "expires_at_ms":2000000000000}),))
            await db.commit()
        class LimitClient(FakeNodeClient):
            async def update_wireguard_peer_limits(self, peer_id, **kwargs):
                self.last_limits = dict(kwargs)
                peer=next(p for p in self.peers if p["peer_id"]==peer_id)
                peer.update({"quota_bytes":kwargs["quota_bytes"],
                             "expires_at_ms":kwargs["expires_at_ms"],
                             "enabled":True,"expired":False})
                return peer
            async def provision_wireguard_peer(self, **kwargs):
                return {"peer_id":"peer-uuid","public_key":"pub-key-expected",
                        "address":"10.8.0.2/32","endpoint":"vpn.example.test:51820",
                        "server_public_key":"server-key","dns":"1.1.1.1",
                        "quota_bytes":kwargs["quota_bytes"],
                        "expires_at_ms":kwargs["expires_at_ms"],"expired":False}
        fake=LimitClient([{"peer_id":"peer-uuid","public_key":"pub-key-expected",
                           "enabled":False,"expired":True,"quota_bytes":1000,
                           "expires_at_ms":1000}])
        link={"panel_type":"node_agent","panel_instance_id":"wg-eu",
              "provider_user_id":"peer-uuid",
              "metadata":{"public_key":"pub-key-expected","quota_bytes":1000,
                          "expires_at_ms":2000000000000}}
        with patch("app.node_agent_sales.build_node_agent_client",
                   return_value=({"node_id":"wg-eu"},fake)) as builder:
            account=dict(self.account); account["username"]="wg-user"
            operation_id,verified,config_peer=await update_node_agent_account_limits(
                self.cfg,7,account,link,order_id=88,operation_type="renewal",
                quota_bytes=5*1024**3,expires_at_ms=2000000000000,reset_usage=True)
        self.assertGreater(operation_id,0)
        self.assertTrue(verified["enabled"])
        self.assertFalse(verified["expired"])
        self.assertEqual(config_peer["quota_bytes"],5*1024**3)
        self.assertTrue(fake.closed)
        builder.assert_called_once_with(self.path,"test-key","wg-eu")
        async with connect(self.path) as db:
            mapping=await (await db.execute(
                "SELECT metadata_json FROM panel_account_links WHERE account_id=7")).fetchone()
            operation=await (await db.execute(
                "SELECT status,operation_type FROM panel_operations WHERE id=?",
                (operation_id,))).fetchone()
        self.assertEqual(json.loads(mapping["metadata_json"])["quota_bytes"],5*1024**3)
        self.assertEqual(operation["operation_type"],"renewal")
        self.assertEqual(operation["status"],"pending")

        # A retry after an uncertain remote response reuses the same journaled
        # operation and reapplies the same limits idempotently.
        fake_retry=LimitClient([{"peer_id":"peer-uuid","public_key":"pub-key-expected",
                                 "enabled":False,"expired":True,"quota_bytes":1000,
                                 "expires_at_ms":1000}])
        with patch("app.node_agent_sales.build_node_agent_client",
                   return_value=({"node_id":"wg-eu"},fake_retry)):
            retry_id,retry_verified,retry_peer=await update_node_agent_account_limits(
                self.cfg,7,account,link,order_id=88,operation_type="renewal",
                quota_bytes=5*1024**3,expires_at_ms=2000003600000,reset_usage=True)
        self.assertEqual(retry_id,operation_id)
        self.assertEqual(fake_retry.last_limits["expires_at_ms"],2000000000000)
        self.assertTrue(retry_verified["enabled"])
        self.assertEqual(retry_peer["peer_id"],"peer-uuid")
        self.assertTrue(fake_retry.closed)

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
