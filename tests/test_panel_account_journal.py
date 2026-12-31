import asyncio
import os
import tempfile
import unittest

from app.db import connect, init_db
from app.panel_accounts import (
    begin_panel_operation,
    bind_panel_account,
    finish_panel_operation,
    get_panel_account_link,
    list_unresolved_panel_operations,
)


class TestPanelAccountJournal(unittest.TestCase):

    def test_unresolved_operation_listing_is_bounded_and_does_not_expose_payloads(self):
        async def go():
            path = tempfile.mktemp()
            await init_db(path, [])
            async with connect(path) as db:
                cur = await db.execute("""
                    INSERT INTO accounts
                    (telegram_id,username,protocol,inbound_id,panel_identity,
                     credential_enc,email,volume_gb,expiry_ms)
                    VALUES(4,'audit_user','vless',0,'pasarguard','enc',
                           'audit@example.invalid',5,0)
                """)
                account_id = int(cur.lastrowid)
                await db.commit()
            op, created = await begin_panel_operation(
                path, account_id=account_id, operation_type="topup",
                idempotency_key="secret-idempotency-key",
                request={"gigabytes": 3, "panel_type": "marzban", "panel_instance_id": "west-1", "provider_user_id": "amin", "private_marker": "must-not-leak"},
            )
            self.assertTrue(created)
            rows = await list_unresolved_panel_operations(path)
            self.assertEqual(len(rows), 1)
            self.assertEqual(rows[0]["id"], op["id"])
            self.assertEqual(rows[0]["status"], "pending")
            self.assertEqual(rows[0]["account_username"], "audit_user")
            self.assertEqual(rows[0]["panel_type"], "marzban")
            self.assertEqual(rows[0]["panel_instance_id"], "west-1")
            self.assertEqual(rows[0]["provider_user_id"], "amin")
            self.assertNotIn("request_json", rows[0])
            self.assertNotIn("result_json", rows[0])
            self.assertNotIn("idempotency_key", rows[0])
            self.assertNotIn("private_marker", str(rows[0]))
            with self.assertRaises(ValueError):
                await list_unresolved_panel_operations(path, limit=True)
            with self.assertRaises(ValueError):
                await list_unresolved_panel_operations(path, limit=501)
            os.unlink(path)
        asyncio.run(go())

    def test_matching_unresolved_operation_is_reused_and_mismatch_is_blocked(self):
        async def go():
            from app.panel_accounts import find_unresolved_panel_operation
            path = tempfile.mktemp()
            await init_db(path, [])
            async with connect(path) as db:
                cur = await db.execute("""
                    INSERT INTO accounts
                    (telegram_id,username,protocol,inbound_id,panel_identity,
                     credential_enc,email,volume_gb,expiry_ms)
                    VALUES(4,'retry_user','wg-c',0,'node-agent','enc',
                           'retry@example.invalid',5,0)
                """)
                account_id = int(cur.lastrowid)
                await db.commit()
            request={"panel_type":"node_agent","node_id":"wg-eu",
                     "peer_id":"peer-1","protocol":"wg-c"}
            op,created=await begin_panel_operation(
                path,account_id=account_id,operation_type="disable",
                idempotency_key="disable-once",request=request)
            self.assertTrue(created)
            retry=await find_unresolved_panel_operation(
                path,account_id=account_id,operation_type="disable",request=request)
            self.assertEqual(retry["id"],op["id"])
            with self.assertRaises(RuntimeError):
                await find_unresolved_panel_operation(
                    path,account_id=account_id,operation_type="enable",request=request)
            os.unlink(path)
        asyncio.run(go())

    def test_provider_mapping_is_persistent_and_scoped_to_panel_instance(self):
        async def go():
            path = tempfile.mktemp()
            await init_db(path, [])
            async with connect(path) as db:
                cur = await db.execute("""
                    INSERT INTO accounts
                    (telegram_id,username,protocol,inbound_id,panel_identity,
                     credential_enc,email,volume_gb,expiry_ms)
                    VALUES(1,'nativeuser','vless',0,'pasarguard','enc',
                           'nativeuser@example.invalid',5,0)
                """)
                account_id = cur.lastrowid
                await db.commit()
            await bind_panel_account(
                path, account_id=account_id, panel_type="pasarguard",
                panel_instance_id="primary", provider_user_id=42,
                provider_username="nativeuser",
                subscription_url="https://sub.example/s/abc",
                group_ids=[7, 9], metadata={"hwid_limit": 2},
            )
            link = await get_panel_account_link(path, account_id)
            self.assertEqual(link["provider_user_id"], "42")
            self.assertEqual(link["group_ids"], [7, 9])
            self.assertEqual(link["metadata"], {"hwid_limit": 2})
            with self.assertRaises(ValueError):
                await bind_panel_account(
                    path, account_id=account_id, panel_type="pasarguard",
                    panel_instance_id="primary", provider_user_id=43,
                    provider_username="otheruser",
                )
            os.unlink(path)
        asyncio.run(go())

    def test_operation_journal_is_idempotent_and_serializes_mutations(self):
        async def go():
            path = tempfile.mktemp()
            await init_db(path, [])
            async with connect(path) as db:
                order_cur = await db.execute("""
                    INSERT INTO orders
                    (telegram_id,plan_code,username,protocol,inbound_id,volume_gb,months,amount)
                    VALUES(1,'test-plan','journaluser','vless',0,5,1,100)
                """)
                order_id = order_cur.lastrowid
                cur = await db.execute("""
                    INSERT INTO accounts
                    (telegram_id,username,protocol,inbound_id,panel_identity,
                     credential_enc,email,volume_gb,expiry_ms)
                    VALUES(1,'journaluser','vless',0,'pasarguard','enc',
                           'journaluser@example.invalid',5,0)
                """)
                account_id = cur.lastrowid
                await db.commit()
            create_op, create_created = await begin_panel_operation(
                path, order_id=order_id, operation_type="create",
                idempotency_key=f"order:{order_id}:create", request={"username": "journaluser"},
            )
            self.assertTrue(create_created)
            self.assertTrue(await finish_panel_operation(
                path, create_op["id"], status="succeeded",
                result={"provider_user_id": "p-900"}, account_id=account_id,
            ))
            create_replay, create_again = await begin_panel_operation(
                path, order_id=order_id, operation_type="create",
                idempotency_key=f"order:{order_id}:create", request={"username": "journaluser"},
            )
            self.assertFalse(create_again)
            self.assertEqual(create_replay["id"], create_op["id"])
            first, created = await begin_panel_operation(
                path, account_id=account_id, operation_type="topup",
                idempotency_key="order:100:topup", request={"bytes": 1024},
            )
            self.assertTrue(created)
            replay, created = await begin_panel_operation(
                path, account_id=account_id, operation_type="topup",
                idempotency_key="order:100:topup", request={"bytes": 1024},
            )
            self.assertFalse(created)
            self.assertEqual(replay["id"], first["id"])
            with self.assertRaises(RuntimeError):
                await begin_panel_operation(
                    path, account_id=account_id, operation_type="renewal",
                    idempotency_key="order:101:renewal", request={"seconds": 86400},
                )
            self.assertTrue(await finish_panel_operation(
                path, first["id"], status="unknown", error="timeout after write",
            ))
            with self.assertRaises(RuntimeError):
                await begin_panel_operation(
                    path, account_id=account_id, operation_type="topup",
                    idempotency_key="order:102:topup", request={"bytes": 2048},
                )
            self.assertTrue(await finish_panel_operation(
                path, first["id"], status="succeeded", result={"confirmed": True},
            ))
            next_op, created = await begin_panel_operation(
                path, account_id=account_id, operation_type="renewal",
                idempotency_key="order:103:renewal", request={"seconds": 86400},
            )
            self.assertTrue(created)
            self.assertGreater(next_op["id"], first["id"])
            os.unlink(path)
        asyncio.run(go())


    def test_native_provider_link_and_create_journal_finalize_atomically(self):
        async def go():
            path = tempfile.mktemp()
            await init_db(path, [])
            async with connect(path) as db:
                order_cur = await db.execute("""
                    INSERT INTO orders
                    (telegram_id,plan_code,username,protocol,inbound_id,volume_gb,months,amount,status)
                    VALUES(7,'native-plan','native_final','vless',0,10,2,500,'processing')
                """)
                order_id = int(order_cur.lastrowid)
                await db.commit()
            operation, created = await begin_panel_operation(
                path, order_id=order_id, operation_type="create",
                idempotency_key=f"order:{order_id}:create",
                request={"plan_code": "native-plan", "username": "native_final"},
            )
            self.assertTrue(created)
            from app.db import finish_order
            values = (
                7, "native_final", "vless", 0, "52", "", "native_final@pasarguard.invalid",
                10, 1900000000000, "active", order_id, "udp",
            )
            await finish_order(
                path, order_id, "52", values,
                provider_link={
                    "panel_type": "pasarguard", "panel_instance_id": "primary",
                    "provider_user_id": "52", "provider_username": "native_final",
                    "subscription_url": "https://sub.example/s/native",
                    "group_ids": [2], "metadata": {"protocol": "vless"},
                    "operation_result": {"provider_user_id": "52"},
                },
                panel_operation_id=operation["id"],
            )
            link = await get_panel_account_link(path, 1)
            self.assertEqual(link["subscription_url"], "https://sub.example/s/native")
            async with connect(path) as db:
                order = await (await db.execute("SELECT status,panel_client_id FROM orders WHERE id=?",(order_id,))).fetchone()
                journal = await (await db.execute("SELECT status,account_id FROM panel_operations WHERE id=?",(operation["id"],))).fetchone()
            self.assertEqual(order["status"], "paid")
            self.assertEqual(order["panel_client_id"], "52")
            self.assertEqual(journal["status"], "succeeded")
            self.assertEqual(journal["account_id"], 1)
            os.unlink(path)
        asyncio.run(go())


    def test_native_topup_and_renewal_journals_finalize_with_orders(self):
        async def go():
            path = tempfile.mktemp()
            await init_db(path, [])
            async with connect(path) as db:
                account_cur = await db.execute("""
                    INSERT INTO accounts
                    (telegram_id,username,protocol,inbound_id,panel_identity,credential_enc,email,volume_gb,expiry_ms)
                    VALUES(9,'native_mut','vless',0,'52','','native_mut@example.invalid',5,1800000000000)
                """)
                account_id = int(account_cur.lastrowid)
                top_cur = await db.execute("""
                    INSERT INTO orders
                    (telegram_id,plan_code,username,protocol,inbound_id,volume_gb,months,amount,status,
                     renewal_account_id,order_type,topup_gb)
                    VALUES(9,'topup','native_mut','vless',0,2,0,100,'processing',?,'topup',2)
                """,(account_id,))
                top_id = int(top_cur.lastrowid)
                await db.commit()
            top_op, created = await begin_panel_operation(
                path, account_id=account_id, operation_type="topup",
                idempotency_key=f"order:{top_id}:topup", request={"gigabytes": 2},
            )
            self.assertTrue(created)
            from app.db import finish_topup
            await finish_topup(path, top_id, account_id, 2, panel_operation_id=top_op["id"])
            async with connect(path) as db:
                row = await (await db.execute("SELECT status FROM panel_operations WHERE id=?",(top_op["id"],))).fetchone()
                account = await (await db.execute("SELECT volume_gb FROM accounts WHERE id=?",(account_id,))).fetchone()
            self.assertEqual(row["status"], "succeeded")
            self.assertEqual(account["volume_gb"], 7)
            async with connect(path) as db:
                ren_cur = await db.execute("""
                    INSERT INTO orders
                    (telegram_id,plan_code,username,protocol,inbound_id,volume_gb,months,amount,status,renewal_account_id)
                    VALUES(9,'renew','native_mut','vless',0,7,1,100,'processing',?)
                """,(account_id,))
                ren_id = int(ren_cur.lastrowid)
                await db.commit()
            ren_op, created = await begin_panel_operation(
                path, account_id=account_id, operation_type="renewal",
                idempotency_key=f"order:{ren_id}:renewal", request={"months": 1},
            )
            self.assertTrue(created)
            from app.db import finish_renewal
            await finish_renewal(path, ren_id, account_id, 1900000000000, 7,
                                 panel_operation_id=ren_op["id"])
            async with connect(path) as db:
                row = await (await db.execute("SELECT status FROM panel_operations WHERE id=?",(ren_op["id"],))).fetchone()
            self.assertEqual(row["status"], "succeeded")
            os.unlink(path)
        asyncio.run(go())


if __name__ == "__main__":
    unittest.main()
